"""Check authors' XDB online COUNT equivalent on a known tiny join."""
import json
import os
from pathlib import Path
import subprocess
import time
import psycopg2

from repro_paths import resolve, location, settings, configure
configure()
here = Path(__file__).resolve().parent
log = (here / 'xdb_smoke_server.log').open('w')
server = subprocess.Popen([str(resolve(settings()['tools']['xdb_bin'])/'postgres'), '-D', str(location('xdb_data')), '-k', settings()['postgres']['socket_dir'], '-p', str(settings()['postgres']['xdb_port']), '-h', settings()['postgres']['host']], stdout=log, stderr=log)
import atexit
def stop():
    if server.poll() is None:
        server.terminate()
        server.wait(timeout=30)
    log.close()
atexit.register(stop)
for attempt in range(100):
    try:
        c = psycopg2.connect('dbname=postgres host=' + settings()['postgres']['socket_dir'] + ' port=' + str(settings()['postgres']['xdb_port']))
        break
    except psycopg2.OperationalError:
        if server.poll() is not None:
            raise RuntimeError((here / 'xdb_smoke_server.log').read_text())
        time.sleep(.1)
else:
    raise RuntimeError('XDB did not become ready')
c.autocommit = True
with c.cursor() as s:
    schema = 'cardest_smoke_' + str(os.getpid())
    s.execute('CREATE SCHEMA ' + schema)
    s.execute('SET search_path=' + schema)
    s.execute('CREATE TABLE a (id bigint PRIMARY KEY)')
    s.execute('CREATE TABLE b (id bigint PRIMARY KEY)')
    s.execute('ALTER TABLE a ADD COLUMN join_key bigint')
    s.execute('ALTER TABLE b ADD COLUMN join_key bigint')
    s.execute('INSERT INTO a SELECT x,x FROM generate_series(1,10) x')
    s.execute('INSERT INTO b SELECT x,x FROM generate_series(1,20) x')
    s.execute('INSERT INTO a VALUES (11,NULL)')
    s.execute('INSERT INTO b VALUES (21,NULL)')
    s.execute('CREATE INDEX ON a(join_key)')
    s.execute('CREATE INDEX ON b(join_key)')
    s.execute('SELECT COUNT(*) FROM a,b WHERE a.join_key=b.join_key')
    truth = s.fetchone()[0]
    s.execute('SELECT ONLINE SUM(1) FROM a,b WHERE a.join_key=b.join_key WITHTIME 100 CONFIDENCE 95 REPORTINTERVAL 100 INITSAMPLE 100')
    rows = s.fetchall()
    assert truth == 10 and abs(float(rows[-1][4])/truth-1) < .05
    print(json.dumps({'columns': [d[0] for d in s.description], 'rows': rows, 'exact_count': truth, 'null_join_keys_tested': True}, default=str))
c.close()
