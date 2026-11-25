"""Independently check count discrepancies after native PRICE E2E finishes.

Run under benchmark_exclusive.py. Leaves the measured database unchanged.
"""
import argparse
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
REP = Path(__file__).resolve().parent
sys.path.insert(0, str(REP))
from price_e2e_original import PG, connect, save
from repro_paths import location, settings
import duckdb
from pilotscope.DBInteractor.PilotDataInteractor import PilotDataInteractor
from pilotscope.PilotConfig import PostgreSQLConfig

p = argparse.ArgumentParser(description=__doc__)
p.add_argument('artifact', type=Path)
p.add_argument('--datasets', nargs='+', default=['imdb', 'stats'], choices=['imdb', 'stats'])
args = p.parse_args()
log = (args.artifact / 'audit_postgres.log').open('w')
server = subprocess.Popen([str(PG / 'postgres'), '-D', str(location('pg_data')), '-k', settings()['postgres']['socket_dir'], '-p', str(settings()['postgres']['native_port']), '-h', settings()['postgres']['host'],
                           '-c', 'shared_preload_libraries=pg_hint_plan', '-c', 'shared_buffers=256MB', '-c', 'work_mem=64MB',
                           '-c', 'max_parallel_workers_per_gather=0'], stdout=log, stderr=log)
audit_path = args.artifact / 'count_audit.json'
audit = json.loads(audit_path.read_text()) if audit_path.exists() else dict(scope='Independent uninjected PostgreSQL COUNT on the same unchanged raw CSV import; no PRICE cardinality injection', datasets={})
try:
    for _ in range(100):
        try:
            connect().close()
            break
        except Exception:
            if server.poll() is not None:
                raise RuntimeError('Audit PostgreSQL failed to start')
            time.sleep(.2)
    for name in args.datasets:
        path = args.artifact / name / 'result.json'
        if not path.exists():
            continue
        d = json.loads(path.read_text())
        discrepancies = []
        audit['datasets'][name] = dict(status='running', count_discrepancies=discrepancies)
        save(audit_path, audit)
        pilot = PilotDataInteractor(PostgreSQLConfig(db=d['database']['name'], db_host=settings()['postgres']['host'], db_port=settings()['postgres']['native_port'],
                                                     db_user=os.environ['USER'], db_user_pwd='', pilotscope_core_host='127.0.0.1',
                                                     sql_execution_timeout=300, once_request_timeout=330))
        with connect(d['database']['name']) as c, c.cursor() as cur:
            cur.execute('SET statement_timeout=300000')
            for row in d['rows']:
                errors = [e for e in row['executions'] if 'Local result differs from common truth' in e.get('error', '')]
                if not errors:
                    continue
                actual = int(re.search(r"common truth', (\d+),", errors[0]['error']).group(1))
                tick = time.perf_counter()
                cur.execute(row['sql'])
                plain = int(cur.fetchone()[0])
                record = dict(index=row['index'], common_truth=row['common_truth'], published_truth=row['published_truth'],
                              injected_result_count=actual, uninjected_result_count=plain,
                              injection_preserves_result=actual == plain, wall_seconds=time.perf_counter()-tick)
                discrepancies.append(record)
                save(audit_path, audit)
                if actual == plain:
                    record['snapshot_validated_reexecutions'] = []
                    cards = {s['sql']: s['cardinality'] for s in row['injected_subqueries']}
                    for repeat in range(3):
                        pilot.push_card(cards)
                        pilot.pull_execution_time()
                        pilot.pull_record()
                        tick = time.perf_counter()
                        executed = pilot.execute(row['sql'])
                        if executed is None:
                            record['snapshot_validated_reexecutions'].append(dict(repeat=repeat, status='timeout', wall_seconds=time.perf_counter()-tick))
                            break
                        count = int(executed.records.iloc[0, 0])
                        assert count == plain, (name, row['index'], count, plain)
                        record['snapshot_validated_reexecutions'].append(dict(repeat=repeat, status='ok', count=count,
                                                                            execution_seconds=executed.execution_time, wall_seconds=time.perf_counter()-tick))
                        save(audit_path, audit)
                print(name, record, flush=True)
            result = dict(status='complete', count_discrepancies=discrepancies)
            if name == 'imdb':
                # Title keys are available in both schemas, allowing a direct
                # audit of raw CSV import against the canonical projected DB.
                canonical = duckdb.connect(str(ROOT / 'imdb_full_study/data/imdb_full.duckdb'), read_only=True)
                canonical.execute('SET threads=1')
                frame = canonical.execute('SELECT id,production_year FROM title').fetchdf()
                canonical.close()
                cur.execute('CREATE TEMP TABLE canonical_title(id DOUBLE PRECISION,production_year DOUBLE PRECISION)')
                buf = io.StringIO()
                frame.to_csv(buf, index=False, header=False, na_rep='\\N')
                buf.seek(0)
                cur.copy_expert("COPY canonical_title FROM STDIN WITH(FORMAT CSV,NULL '\\N')", buf)
                cur.execute('SELECT t.id,t.production_year,c.production_year FROM title t FULL JOIN canonical_title c ON t.id=c.id WHERE t.production_year IS DISTINCT FROM c.production_year ORDER BY t.id')
                result['title_year_import_differences'] = [dict(id=r[0], raw_postgresql_year=r[1], canonical_year=r[2]) for r in cur.fetchall()]
            audit['datasets'][name] = result
            save(args.artifact / 'count_audit.json', audit)
finally:
    subprocess.run([str(PG / 'pg_ctl'), '-D', str(location('pg_data')), '-m', 'fast', 'stop'], stdout=log, stderr=log)
    server.wait(timeout=30)
    log.close()
