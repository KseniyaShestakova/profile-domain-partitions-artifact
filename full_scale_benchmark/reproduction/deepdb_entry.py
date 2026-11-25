"""Run original DeepDB, using DuckDB for its exact training COUNT queries.

Only DBConnection.get_result is redirected; sample construction, RDC ensemble
selection, RSPN learning and inference are unchanged. This backend substitution
must be disclosed with preprocessing times. It is not PostgreSQL reproduction.
"""
import argparse
import json
from pathlib import Path
import runpy
import sys
import time

p = argparse.ArgumentParser()
p.add_argument('--count-database', type=Path, required=True)
p.add_argument('--count-log', type=Path, required=True)
p.add_argument('script', type=Path)
args, remaining = p.parse_known_args()
sys.path.insert(0, str(args.script.resolve().parent))
import duckdb
from ensemble_compilation.physical_db import DBConnection

db = duckdb.connect(str(args.count_database.resolve()), read_only=True)
db.execute("SET memory_limit='4GB'")
db.execute('SET threads=1')


def exact_count(self, statement):
    if not statement.strip().upper().startswith('SELECT COUNT(*) FROM '):
        raise ValueError('Unexpected non-COUNT training query: ' + statement)
    start = time.perf_counter()
    count = int(db.execute(statement).fetchone()[0])
    with args.count_log.open('a') as stream:
        stream.write(json.dumps({'sql': statement, 'count': count,
            'seconds': time.perf_counter() - start, 'engine': 'DuckDB ' + duckdb.__version__}) + '\n')
    return count


DBConnection.get_result = exact_count
sys.argv = [str(args.script)] + remaining
try:
    runpy.run_path(str(args.script), run_name='__main__')
finally:
    db.close()
