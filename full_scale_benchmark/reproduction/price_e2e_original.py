"""PRICE checkpoint + native PilotScope/PostgreSQL E2E, with incremental evidence.

Run under benchmark_exclusive.py. No shared DuckDB optimizer or adapted PRICE
features are used. Like PRICE benchmark/e2e.py, neural join predictions are
prepared offline and single-table cardinalities are exact (oracle). They are
recounted on this snapshot. SQL matching is semantic rather than positional.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import traceback

from repro_paths import location, artifact_path, settings, resolve, configure
configure()
ROOT = Path(__file__).resolve().parents[2]
HERE = ROOT / 'full_scale_benchmark'
REP = HERE / 'reproduction'
PRICE = HERE / 'vendor/PRICE'
PILOT = HERE / 'vendor/PilotScope'
PG = resolve(settings()['tools']['pg_bin'])
sys.path[:0] = [str(REP / 'deps_pilot'), str(PILOT), str(REP)]
import psycopg2
import sqlglot
from sqlglot import exp
from price_common_subset import fingerprint


def digest(p):
    h = hashlib.sha256()
    with Path(p).open('rb') as f:
        for b in iter(lambda: f.read(1024 * 1024), b''):
            h.update(b)
    return h.hexdigest()


def key(sql):
    tree = sqlglot.parse_one(sql)
    if tree.args.get('where') is None:
        return json.dumps((sorted(t.name.lower() for t in tree.find_all(exp.Table)), [], []))
    return json.dumps(fingerprint(sql))


def save(path, data):
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(data, indent=2, allow_nan=False) + '\n')
    tmp.replace(path)


def connect(db='postgres'):
    c = psycopg2.connect(dbname=db, host=settings()['postgres']['host'], port=settings()['postgres']['native_port'])
    c.autocommit = True
    return c


def load_database(name, manifest, out):
    dbname = 'price_original_' + name
    c = connect()
    try:
      with c.cursor() as cur:
        cur.execute('SELECT 1 FROM pg_database WHERE datname=%s', (dbname,))
        exists = bool(cur.fetchone())
        if exists:
            if manifest.get('database', {}).get('name') == dbname:
                with connect(dbname) as existing, existing.cursor() as check:
                    for table, count in manifest['database']['counts'].items():
                        check.execute('SELECT count(*) FROM ' + table)
                        assert check.fetchone()[0] == count
                return dbname
            with connect(dbname) as existing, existing.cursor() as check:
                check.execute("SELECT count(*) FROM pg_tables WHERE schemaname='public'")
                if check.fetchone()[0]:
                    raise RuntimeError('Refusing to reuse existing unverified database: ' + dbname)
        else:
            cur.execute('CREATE DATABASE ' + dbname)
    finally:
        c.close()
    start = time.perf_counter()
    counts = {}
    sources = {}
    indexes = []
    with connect(dbname) as c, c.cursor() as cur:
        if name == 'imdb':
            ddl = (PILOT / 'pilotscope/Dataset/Imdb/imdb_tiny.sql').read_text()
            data = REP / 'data/imdb'
            for path in sorted(data.glob('*.csv')):
                table = path.stem
                definition = re.search(r'CREATE TABLE public\.' + table + r' \([\s\S]*?\n\);', ddl).group()
                definition = definition.replace('imdb_tiny_', 'imdb_')
                definition = re.sub(r'character varying\(\d+\)', 'character varying', definition)
                cur.execute(definition)
                with path.open() as f:
                    cur.copy_expert('COPY ' + table + " FROM STDIN WITH (FORMAT CSV, ESCAPE E'\\\\')", f)
                sources[table] = dict(path=str(path), sha256=digest(path))
                cur.execute('SELECT count(*) FROM ' + table)
                counts[table] = cur.fetchone()[0]
                indexes.append('ALTER TABLE ' + table + ' ADD PRIMARY KEY (id)')
            for statement in re.findall(r'CREATE INDEX [^;]+;', ddl):
                if any('ON public.' + t + ' ' in statement for t in counts):
                    indexes.append(statement)
        else:
            data = location('native_stats_source') / 'datas/datasets/stats'
            for path in sorted(data.glob('*.csv')):
                table = path.stem
                columns = path.open().readline().strip().split('|')
                cur.execute('CREATE TABLE ' + table + '(' + ','.join('"' + col + '" DOUBLE PRECISION' for col in columns) + ')')
                with path.open() as f:
                    cur.copy_expert('COPY ' + table + " FROM STDIN WITH (FORMAT CSV, DELIMITER '|', HEADER TRUE, NULL 'NULL')", f)
                cur.execute('SELECT count(*) FROM ' + table)
                counts[table] = cur.fetchone()[0]
                sources[table] = dict(path=str(path), sha256=digest(path))
                indexes.append('ALTER TABLE ' + table + ' ADD PRIMARY KEY (id)')
                for column in columns:
                    if column.endswith('id') and column != 'id':
                        indexes.append('CREATE INDEX ON ' + table + '(' + column + ')')
        ingestion = time.perf_counter() - start
        tick = time.perf_counter()
        for statement in indexes:
            cur.execute(statement)
        cur.execute('ANALYZE')
        analyze = time.perf_counter() - tick
        cur.execute('SELECT version()')
        version = cur.fetchone()[0]
        cur.execute('SELECT pg_database_size(current_database())')
        size = cur.fetchone()[0]
    manifest['database'] = dict(name=dbname, counts=counts, sources=sources, indexes=indexes,
                                ingestion_seconds=ingestion, index_and_analyze_seconds=analyze,
                                version=version, bytes=size)
    save(out / 'result.json', manifest)
    return dbname


def evaluate(name, dbname, predictions, out, args, manifest):
    from pilotscope.DBInteractor.PilotDataInteractor import PilotDataInteractor
    from pilotscope.PilotConfig import PostgreSQLConfig
    config = PostgreSQLConfig(db=dbname, db_host=settings()['postgres']['host'], db_port=settings()['postgres']['native_port'],
                              db_user=os.environ['USER'], db_user_pwd='',
                              pilotscope_core_host='127.0.0.1',
                              sql_execution_timeout=args.timeout, once_request_timeout=args.timeout + 30)
    pilot = PilotDataInteractor(config)
    rows = json.loads((predictions / (name + '.json')).read_text())['queries']
    original_truths = {key(line.split('||')[0]): float(line.split('||')[1]) for line in (PRICE / 'datas/workloads/test' / name / 'workloads_all.sql').read_text().splitlines()}
    full = [r for r in rows if r['sql'].startswith('select')]
    labels = json.loads((ROOT / ('imdb_full_study/queries.json' if name == 'imdb' else 'real_ce_benchmark/results.json')).read_text())
    if isinstance(labels, dict):
        labels = labels['rows']
    assert len(full) == len(labels)
    retained = manifest['rows'] if args.continue_from_checkpoint else []
    allowed = set(args.only_indices) if args.only_indices is not None else set(range(len(full)))
    assert allowed <= set(range(len(full))), 'Invalid query index'
    prior_by_index = {r['index']: r for r in retained}
    retry = {r['index'] for r in retained if args.retry_timeouts and r['index'] in allowed and any(e['status'] == 'timeout' for e in r['executions'])}
    finished = {r['index'] for r in retained if r.get('status') in ('ok', 'partial_or_failed', 'preparation_error') and r['index'] not in retry}
    manifest['rows'] = [r for r in retained if r['index'] in finished]
    with connect(dbname) as c, c.cursor() as cur:
        cur.execute('SET statement_timeout=%s', (int(args.timeout * 1000),))
        for index, row in enumerate(full):
            if index in finished or index not in allowed:
                continue
            if args.limit and index >= args.limit:
                break
            sql = row['sql']
            stop = full[index + 1]['line'] - 1 if index + 1 < len(full) else len(rows)
            block = rows[row['line'] - 1:stop]
            # Match only within this full query's original subplan block. An
            # equivalent SQL from another query can have different cached PG
            # inputs or join-tree features and is not interchangeable here.
            by_sql = {key(r['sql']): r for r in block if r['status'] == 'ok'}
            assert fingerprint(sql) == fingerprint(labels[index]['sql'], -28800 if name == 'stats' else 0)
            record = dict(index=index, sql=sql, common_truth=labels[index]['truth'],
                          published_truth=row['truth'], full_query_estimate=row['estimate'],
                          sql_equivalence_verified=True, executions=[], status='running', timeout_seconds=args.timeout)
            if index in retry:
                prior = prior_by_index[index]
                record['previous_attempts'] = prior.get('previous_attempts', []) + [dict(
                    timeout_seconds=prior.get('timeout_seconds', manifest['initial_timeout_seconds']),
                    status=prior['status'], executions=prior['executions'],
                    archive=manifest['continued_from']['archive'])]
            manifest['rows'].append(record)
            manifest['rows'].sort(key=lambda r: r['index'])
            try:
                tick = time.perf_counter()
                pilot.pull_subquery_card()
                pulled = pilot.execute(sql)
                if pulled is None:
                    raise TimeoutError('PilotScope subquery collection timed out')
                cards, details = {}, []
                for sub, pgcard in pulled.subquery_2_card.items():
                    tree = sqlglot.parse_one(sub)
                    nt = len(list(tree.find_all(exp.Table)))
                    if nt == 1:
                        cur.execute(sub)
                        value = cur.fetchone()[0]
                        origin = 'exact single-table count, original PRICE E2E convention'
                    else:
                        predicted = by_sql.get(key(sub))
                        if predicted is None:
                            # One published STATS subplan omits comments.score=0.
                            # Reuse an original equivalence-tree representation,
                            # preserve EVERY live filter, and run original inference.
                            semantic = json.loads(key(sub))
                            base = next((r for r in block if json.loads(key(r['sql']))[:2] == semantic[:2]), None)
                            if base is None or key(sub) not in original_truths:
                                raise ValueError('No original query graph/truth for live subquery: ' + sub)
                            def conditions(node):
                                if isinstance(node, exp.Paren):
                                    return conditions(node.this)
                                if isinstance(node, exp.And):
                                    return conditions(node.this) + conditions(node.expression)
                                return [node]
                            def join(node):
                                return isinstance(node, exp.EQ) and isinstance(node.this, exp.Column) and isinstance(node.expression, exp.Column)
                            corrected = sqlglot.parse_one(base['sql'])
                            joins = [x.copy() for x in conditions(corrected.args['where'].this) if join(x)]
                            filters = [x.copy() for x in conditions(tree.args['where'].this) if not join(x)]
                            corrected.set('where', exp.Where(this=exp.and_(*(joins + filters))))
                            corrected_sql = corrected.sql()
                            assert key(corrected_sql) == key(sub)
                            supplement = out / ('supplement_' + str(index) + '_' + str(len(details)))
                            workload = supplement.with_suffix('.sql')
                            workload.write_text(corrected_sql + '||' + str(original_truths[key(sub)]) + '||' + str(pgcard) + '\n')
                            source = json.loads((predictions / 'manifest.json').read_text())['source_directory']
                            with supplement.with_suffix('.log').open('w') as f:
                                subprocess.run([sys.executable, str(REP / 'price_checkpoint.py'), '--datasets', name, '--source', source,
                                                '--workload', str(workload), '--output', str(supplement), '--threads', '1'], stdout=f, stderr=subprocess.STDOUT, check=True)
                            predicted = json.loads((supplement / (name + '.json')).read_text())['queries'][0]
                            if predicted['status'] != 'ok':
                                raise ValueError('Original feature extractor could not represent corrected subquery')
                            predicted['published_subplan_correction'] = dict(original_sql=base['sql'], live_sql=sub, feature_sql=corrected_sql,
                                                                           reason='Published feature workload omits a live predicate; retained original join tree and restored all live filters',
                                                                           manifest=str(supplement / 'manifest.json'), postgres_input='fresh PilotScope subquery estimate')
                            by_sql[key(sub)] = predicted
                        value = predicted['estimate']
                        origin = 'original PRICE checkpoint'
                    cards[sub] = float(value)
                    details.append(dict(sql=sub, cardinality=float(value), postgres_cardinality=pgcard, source=origin))
                    if nt > 1 and predicted.get('published_subplan_correction'):
                        details[-1]['published_subplan_correction'] = predicted['published_subplan_correction']
                    if nt > 1:
                        details[-1]['checkpoint_source_line'] = predicted['line']
                record.update(subquery_preparation_seconds=time.perf_counter()-tick, injected_subqueries=details)
                if not cards:
                    raise RuntimeError('No optimizer subqueries returned: PilotScope is not active')
                pilot.push_card(cards)
                pilot.pull_physical_plan()
                planned = pilot.execute(sql)
                record['injected_physical_plan'] = planned.physical_plan
                save(out / 'result.json', manifest)
                for repeat in range(args.repeats):
                    tick = time.perf_counter()
                    measurement = {}
                    try:
                        pilot.push_card(cards)
                        pilot.pull_execution_time()
                        # Returning the scalar count verifies the local data snapshot.
                        pilot.pull_record()
                        result = pilot.execute(sql)
                        wall = time.perf_counter() - tick
                        if result is None:
                            record['executions'].append(dict(repeat=repeat, status='timeout', wall_seconds=wall))
                            break
                        count = int(result.records.iloc[0, 0])
                        measurement = dict(count=count, execution_seconds=result.execution_time)
                        if count != int(record['common_truth']):
                            raise AssertionError(('Local result differs from common truth', count, record['common_truth']))
                        record['executions'].append(dict(repeat=repeat, status='ok', count=count,
                                                         execution_seconds=result.execution_time, wall_seconds=wall))
                    except Exception:
                        record['executions'].append(dict(repeat=repeat, status='error', wall_seconds=time.perf_counter()-tick, error=traceback.format_exc(), **measurement))
                        break
                    finally:
                        save(out / 'result.json', manifest)
                record['status'] = 'ok' if len(record['executions']) == args.repeats and all(e['status'] == 'ok' for e in record['executions']) else 'partial_or_failed'
            except Exception:
                record.update(status='preparation_error', error=traceback.format_exc())
                if 'server closed the connection unexpectedly' in record['error'] or 'database system is in recovery mode' in record['error']:
                    manifest['status'] = 'infrastructure_failed'
                    save(out / 'result.json', manifest)
                    raise RuntimeError('PilotScope server failed; stopping instead of treating other queries as failures')
            save(out / 'result.json', manifest)
            print(name, index, record['status'], [(e['status'], e.get('execution_seconds')) for e in record['executions']], flush=True)
    manifest['status'] = 'complete' if all(r['status'] == 'ok' for r in manifest['rows']) else 'complete_with_query_failures'
    manifest['summary'] = dict(queries=len(manifest['rows']), succeeded=sum(r['status'] == 'ok' for r in manifest['rows']),
                               successful_executions=sum(e['status'] == 'ok' for r in manifest['rows'] for e in r['executions']))
    save(out / 'result.json', manifest)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output', type=Path, required=True)
    p.add_argument('--timeout', type=float, default=300)
    p.add_argument('--repeats', type=int, default=3)
    p.add_argument('--limit', type=int, default=0)
    p.add_argument('--resume', action='store_true', help='Reuse recorded database/checkpoint after interruption; archive previous result and rerun E2E')
    p.add_argument('--continue-from-checkpoint', action='store_true', help='With --resume, preserve finished query rows and run only pending queries')
    p.add_argument('--retry-timeouts', action='store_true', help='With --continue-from-checkpoint, rerun only selected timed-out rows; preserve previous attempts')
    p.add_argument('--only-indices', nargs='+', type=int, help='Run only these zero-based query indices')
    p.add_argument('--datasets', nargs='+', default=['imdb', 'stats'], choices=['imdb', 'stats'])
    args = p.parse_args()
    if args.continue_from_checkpoint and not args.resume:
        p.error('--continue-from-checkpoint requires --resume')
    if args.retry_timeouts:
        p.error('Timeout retries are disabled by the reported 300-second censoring protocol')
    if args.timeout != 300:
        p.error('The reported PRICE protocol requires --timeout 300')
    args.output.mkdir(parents=True, exist_ok=args.resume)
    console = (args.output / 'run.log').open('a', buffering=1)
    class Tee:
        def __init__(self, stream):
            self.stream = stream
        def write(self, data):
            console.write(data)
            return self.stream.write(data)
        def flush(self):
            console.flush()
            self.stream.flush()
    sys.stdout, sys.stderr = Tee(sys.stdout), Tee(sys.stderr)
    log = (args.output / 'postgres.log').open('a')
    server = subprocess.Popen([str(PG / 'postgres'), '-D', str(location('pg_data')), '-k', settings()['postgres']['socket_dir'], '-p', str(settings()['postgres']['native_port']), '-h', settings()['postgres']['host'],
                               '-c', 'shared_preload_libraries=pg_hint_plan', '-c', 'shared_buffers=256MB',
                               '-c', 'work_mem=64MB', '-c', 'max_parallel_workers_per_gather=0'], stdout=log, stderr=log)
    try:
        for _ in range(100):
            try:
                connect().close()
                break
            except psycopg2.OperationalError:
                if server.poll() is not None:
                    raise RuntimeError('PilotScope PostgreSQL failed; see postgres.log')
                time.sleep(.2)
        for name in args.datasets:
            out = args.output / name
            out.mkdir(exist_ok=args.resume)
            previous = None
            if (out / 'result.json').exists():
                if not args.resume:
                    raise FileExistsError(out / 'result.json')
                previous = json.loads((out / 'result.json').read_text())
                archive = out / ('result_before_resume_' + str(time.time_ns()) + '.json')
                archive.write_text(json.dumps(previous, indent=2) + '\n')
            source = PRICE if name == 'imdb' else location('native_stats_source')
            manifest = dict(status='preparing', dataset=name, timeout_seconds=args.timeout, repeats=args.repeats,
                            pipeline='original PRICE checkpoint, original SQL features/padding/model, PilotScope cardinality injection, native PostgreSQL optimizer/executor',
                            timing_scope='PilotScope execution seconds; offline feature/model inference and subquery/oracle preparation recorded separately, as in PRICE benchmark/e2e.py',
                            original_script_timeout_note='PRICE script sets 300000; current PilotScope client multiplies timeout by 1000. This run explicitly sets 300 seconds.',
                            postgres_feature_inputs='published workload PostgreSQL cardinality fields, as in the verified original checkpoint reproduction; not fresh online EXPLAIN inputs',
                            single_table_policy='exact local counts, following original PRICE E2E oracle convention',
                            adaptations=['CPU checkpoint inference; existing price_checkpoint.py bounded batching', 'semantic SQL matching instead of positional subquery matching',
                                         'scalar result collection for truth verification; incremental timeout/error recording',
                                         'STATS uses original-script rebuilt statistics and verified numeric timestamp encoding',
                                         'IMDb uses six complete original CSV tables and PilotScope IMDb DDL/indexes; STATS numeric CSV snapshot with PK/FK indexes; physical schema is recorded',
                                         'macOS compiler-only fixes: missing function declarations/includes, void return, GNU linker flag removal'],
                            source_commits={str(s.relative_to(ROOT)): subprocess.check_output(['git', '-C', str(s), 'rev-parse', 'HEAD'], text=True).strip() for s in [PRICE, PILOT, HERE / 'vendor/PilotScopePostgreSQL']},
                            checkpoint_sha256=digest(source / 'results/model_params.pth'), rows=[])
            manifest['runner_sha256'] = digest(__file__)
            manifest['initial_timeout_seconds'] = previous.get('initial_timeout_seconds', previous['timeout_seconds']) if previous else args.timeout
            manifest['adaptations'].append('PilotScope parser memory fixes: replace dangling stack enum pointer with query-context allocation and terminate copied JSON buffer')
            manifest['server_settings'] = dict(shared_buffers='256MB', work_mem='64MB', max_parallel_workers_per_gather=0, port=settings()['postgres']['native_port'])
            if previous and previous.get('database'):
                manifest['database'] = previous['database']
            if previous and args.continue_from_checkpoint:
                assert previous['checkpoint_sha256'] == manifest['checkpoint_sha256']
                assert previous['repeats'] == args.repeats
                assert (args.retry_timeouts and args.timeout >= previous['timeout_seconds']) or previous['timeout_seconds'] == args.timeout
                manifest['rows'] = previous['rows']
                manifest['continued_from'] = dict(archive=str(archive), sha256=digest(archive), runner_sha256=previous.get('runner_sha256'))
            (out / 'pilotscope_postgresql_macos.patch').write_bytes(subprocess.check_output(['git', '-C', str(HERE / 'vendor/PilotScopePostgreSQL'), 'diff']))
            save(out / 'result.json', manifest)
            dbname = load_database(name, manifest, out)
            predictions = out / 'checkpoint'
            command = [sys.executable, str(REP / 'price_checkpoint.py'), '--datasets', name, '--source', str(source), '--output', str(predictions), '--threads', '1']
            if not predictions.exists():
                with (out / 'checkpoint.log').open('w') as f:
                    subprocess.run(command, stdout=f, stderr=subprocess.STDOUT, check=True)
            else:
                saved = json.loads((predictions / 'manifest.json').read_text())
                assert saved['checkpoint_sha256'] == manifest['checkpoint_sha256']
            manifest['checkpoint_manifest'] = str(predictions / 'manifest.json')
            evaluate(name, dbname, predictions, out, args, manifest)
    finally:
        subprocess.run([str(PG / 'pg_ctl'), '-D', str(location('pg_data')), '-m', 'fast', 'stop'], stdout=log, stderr=log)
        server.wait(timeout=30)
        log.close()


if __name__ == '__main__':
    main()
