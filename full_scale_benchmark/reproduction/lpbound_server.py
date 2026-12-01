"""Persistent original LpBound Python frontend, isolated from legacy ML packages."""
import contextlib
import json
from pathlib import Path
import sys
import traceback

artifact = Path(sys.argv[1]).resolve()
source = Path(__file__).resolve().parents[1] / 'vendor/LpBound'
sys.path.insert(0, str(source / 'src'))
with contextlib.redirect_stdout(sys.stderr):
    import duckdb
    original_duckdb_connect=duckdb.connect
    def single_thread_connect(*args,**kwargs):
        kwargs['config']=dict(kwargs.get('config',{}),threads=1,memory_limit='8GB')
        return original_duckdb_connect(*args,**kwargs)
    duckdb.connect=single_thread_connect
    from lpbound.config.paths import LpBoundPaths
    from lpbound.config.lpbound_config import LpBoundConfig
    from lpbound.acyclic.lpbound import estimate
    result = json.loads((artifact / 'result.json').read_text())
    benchmark = result.get('benchmark', 'stats')
    LpBoundPaths.DATA_DIR = artifact / ('deployment' if result.get('deployment_parity') else 'data')
    config = LpBoundConfig(benchmark_name=benchmark, num_mcvs=5000, num_buckets=128, p_max=10)
    if result.get('deployment_parity'):
        from lpbound.duckdb_adapter.duckdb_manager import DatabaseManager
        original_connect = DatabaseManager.create_or_load_db
        def limited_connect(self, read_only=False):
            con = original_connect(self, read_only)
            con.execute('SET threads=1')
            con.execute("SET memory_limit='8GB'")
            return con
        DatabaseManager.create_or_load_db = limited_connect
        counts = result['base_counts']
    else:
        db = duckdb.connect(str(artifact / 'data/duckdb/stats_duckdb.db'), read_only=True)
        names = ['badges', 'comments', 'postHistory', 'postLinks', 'posts', 'tags', 'users', 'votes']
        counts = {t: db.execute('SELECT COUNT(*) FROM "' + t + '"').fetchone()[0] for t in names}
        db.close()
print(json.dumps({'ready': True, 'base_counts': counts, 'duckdb_threads':1}), flush=True)
for line in sys.stdin:
    try:
        request = json.loads(line)
        with contextlib.redirect_stdout(sys.stderr):
            value = counts[request['singleton']] if request.get('singleton') else float(estimate(request['sql'].replace('::timestamp', ''), config))
        print(json.dumps({'estimate': value}, allow_nan=False), flush=True)
    except Exception:
        print(json.dumps({'error': traceback.format_exc()}), flush=True)
