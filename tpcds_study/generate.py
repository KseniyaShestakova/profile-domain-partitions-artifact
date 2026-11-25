"""Generate SF1 once, using the already downloaded official DuckDB extension."""
import gzip,json,time
from pathlib import Path
import duckdb

ROOT=Path(__file__).resolve().parent
data=ROOT/'data';data.mkdir(exist_ok=True)
target=data/'tpcds_sf1.duckdb'
if target.exists():
    raise SystemExit('Database already exists; reuse it or choose a separate generation directory.')
extension=data/'tpcds.duckdb_extension'
extension.write_bytes(gzip.decompress((data/'tpcds.duckdb_extension.gz').read_bytes()))
db=duckdb.connect(str(target))
db.execute('SET threads=1');db.execute("SET memory_limit='6GB'")
db.execute("LOAD '"+str(extension.resolve())+"'")
start=time.perf_counter();db.execute('CALL dsdgen(sf=1)');seconds=time.perf_counter()-start
tables=db.execute('SHOW TABLES').fetchall();assert len(tables)==24
assert db.execute('SELECT COUNT(*) FROM customer').fetchone()[0]==100000
db.close()
(ROOT/'generation.json').write_text(json.dumps(dict(scale_factor=1,duckdb_version=duckdb.__version__,seconds=seconds,tables=len(tables)),indent=2))
print('Generated TPC-DS SF 1 in',seconds,'seconds')
