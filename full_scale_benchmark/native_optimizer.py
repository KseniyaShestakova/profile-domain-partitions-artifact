"""Native DuckDB research integration for the common numeric workloads.

Every repetition calls the estimator afresh for all connected subsets, installs
those estimates, prepares unrestricted SQL with native optimizer passes enabled,
and executes that prepared physical plan. No old predictions are replayed.
"""
import hashlib
import json
import math
import os
import threading
import time
import tempfile
from pathlib import Path

from common import ROOT, sql, subset
from native_duckdb.connection import Connection

_connections = {}


def connection(original):
    key = id(original)
    if key in _connections:
        return _connections[key]
    library = Path(os.environ['CARDEST_NATIVE_DUCKDB_LIBRARY']).resolve()
    db = Connection(library)
    db.query('SET threads=1')
    db.query("SET memory_limit='8GB'")
    db.query("SET disabled_optimizers=''")
    expected = {
        t: original.execute('SELECT COUNT(*) FROM "' + t + '"').fetchone()[0]
        for t, in original.execute('SHOW TABLES').fetchall()}
    imdb_tables = {'cast_info', 'movie_companies', 'movie_info', 'movie_info_idx', 'movie_keyword', 'title'}
    temporary = None
    if set(expected) == imdb_tables and expected.get('title') == 2528312:
        source = ROOT / 'imdb_full_study/data/imdb_full.duckdb'
    else:
        # A DuckDB snapshot preserves numeric values, NULLs and SQL types exactly
        # without CSV conversion or a dependency on the Parquet extension.
        temporary = tempfile.TemporaryDirectory(prefix='cardest-native-')
        source = Path(temporary.name) / 'source.duckdb'
        original.execute("ATTACH '" + str(source).replace("'", "''") + "' AS cardest_snapshot")
        try:
            for table in expected:
                name = '"' + table.replace('"', '""') + '"'
                original.execute(f'CREATE TABLE cardest_snapshot.{name} AS SELECT * FROM {name}')
        finally:
            original.execute('DETACH cardest_snapshot')
    db.query("ATTACH '" + str(source).replace("'", "''") + "' AS source (READ_ONLY)")
    for table, count in expected.items():
        db.query(f'CREATE TABLE "{table}" AS SELECT * FROM source."{table}"')
        if int(db.query(f'SELECT COUNT(*) FROM "{table}"')[0][0]) != count:
            raise AssertionError(('Source population mismatch', table))
        old_schema = [(r[0], r[1]) for r in original.execute(f'DESCRIBE "{table}"').fetchall()]
        new_schema = [(r[0], r[1]) for r in db.query(f'DESCRIBE "{table}"')]
        if old_schema != new_schema:
            raise AssertionError(('Source schema mismatch', table, old_schema, new_schema))
    db.query('DETACH source')
    if temporary is not None:
        temporary.cleanup()
    db.query('ANALYZE')
    db.metadata = dict(version=db.lib.duckdb_library_version().decode(), library=str(library),
                       library_sha256=hashlib.sha256(library.read_bytes()).hexdigest(),
                       source_database=str(source) if temporary is None else 'Temporary exact snapshot of original executor tables', table_rows=expected,
                       disabled_optimizers='', threads=1, memory_limit='8GB')
    build_manifest = library.parent / 'build_manifest.json'
    if build_manifest.exists():
        db.metadata['build_manifest'] = json.loads(build_manifest.read_text())
    db.metadata['integration_sha256'] = {
        str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in [Path(__file__), ROOT / 'full_scale_benchmark/native_duckdb/connection.py',
                  ROOT / 'full_scale_benchmark/native_duckdb/duckdb-v1.4.5.patch']}
    _connections[key] = db
    return db


def estimates_for(query, estimator):
    from optimizer import connected
    atoms = query[0]
    names = [a[0] for a in atoms]
    if len(set(names)) != len(names):
        raise ValueError('Table-subset injection does not support self joins')
    masks = sorted((m for m in range(1, 1 << len(atoms)) if connected(query, m)),
                   key=lambda m: (bin(m).count('1'), m))
    batch = estimator.estimate_subplans(query, masks) if hasattr(estimator, 'estimate_subplans') else None
    estimates = {}
    for mask in masks:
        value = float(batch[mask] if batch is not None else estimator.estimate(subset(query, mask)))
        if not math.isfinite(value) or value < 0 or value >= 2**63:
            raise ValueError(('Invalid injected estimate', mask, value))
        estimates[tuple(sorted(names[i] for i in range(len(names)) if mask & (1 << i)))] = value
    return estimates


def verify_plan(plan, estimates):
    """Check scan and join estimates in the final physical plan, not only hook calls."""
    checked = []
    def visit(node):
        info = node.get('extra_info', {})
        table = info.get('Table')
        tables = [table] if table else [t for child in node.get('children', []) for t in visit(child)]
        name = node['name'].strip()
        if estimates and (table or 'JOIN' in name):
            key = tuple(sorted(tables))
            expected = int(estimates[key])
            actual = int(info['Estimated Cardinality'])
            if actual != expected:
                raise AssertionError(('Physical estimate mismatch', name, key, actual, expected))
            checked.append(dict(operator=name, tables=list(key), estimate=actual))
        return tables
    for root in plan:
        visit(root)
    return checked


def verify_injection_trace(trace, estimates, allow_empty=False):
    """Check every actual prepare-time read, including stale/cross-query maps."""
    if estimates and not trace and not allow_empty:
        raise AssertionError('Native optimizer consumed no supplied estimates')
    for event in trace:
        key = tuple(sorted(event['tables']))
        if key not in estimates or event['estimate'] != estimates[key]:
            raise AssertionError(('Native consumed cardinality differs from supplied map',
                                  key, event['estimate'], estimates.get(key)))
    return len(trace)


def audit_original_context(query, estimator, estimates):
    if estimates and hasattr(estimator, 'audit_native_batch'):
        from optimizer import connected
        masks = sorted((m for m in range(1, 1 << len(query[0])) if connected(query, m)),
                       key=lambda m: (bin(m).count('1'), m))
        reference = estimator.audit_native_batch(query, masks)
        for mask in masks:
            names = tuple(sorted(query[0][i][0] for i in range(len(query[0])) if mask & (1 << i)))
            if not math.isclose(estimates[names], float(reference[mask]), rel_tol=1e-10, abs_tol=1e-8):
                raise AssertionError(('Original full-context prefix audit failed', mask, estimates[names], reference[mask]))
        return dict(matches=True, context='Original API in identical full-query context and topological prefix requests',
                             reference={str(m): float(reference[m]) for m in masks},
                             timing='Independent validation outside online timing; online histogram preparation remains charged')


def execute(original, query, estimator, truth, timeout_seconds):
    db = connection(original)  # Common loading and ANALYZE are outside online time.
    statement = sql(query)
    start = time.perf_counter()
    # Native DuckDB is the unmodified-CE control and does not pay for external CE.
    native_control = type(estimator).__name__ == 'DuckDB'
    estimates = {} if native_control else estimates_for(query, estimator)
    db.install(estimates)
    estimate_seconds = time.perf_counter() - start
    # Audit EXPLAIN outside reported online timings, with identical estimate map.
    try:
        context_audit = audit_original_context(query, estimator, estimates)
        physical = json.loads(db.query('EXPLAIN (FORMAT JSON) ' + statement)[0][1])
        verification = verify_plan(physical, estimates)
        def contains_empty(nodes):
            return any(n['name'].strip() == 'EMPTY_RESULT' or contains_empty(n.get('children', [])) for n in nodes)
        simplified_empty = contains_empty(physical)
        db.install(estimates)
        timer = threading.Timer(timeout_seconds, db.interrupt)
        timer.start()
        prepared = None
        try:
            tick = time.perf_counter()
            prepared = db.prepare(statement)
            native_planning = time.perf_counter() - tick
            trace = db.trace()
            trace_verified = verify_injection_trace(trace, estimates, allow_empty=simplified_empty)
            tick = time.perf_counter()
            count = int(db.execute_prepared(prepared)[0][0])
            execution = time.perf_counter() - tick
            if count != int(truth):
                raise AssertionError(('Wrong native query result', count, truth))
        finally:
            timer.cancel()
            timer.join()
            if prepared:
                db.destroy_prepared(prepared)
        result = dict(status='ok', optimizer='native_duckdb_injected' if estimates else 'native_duckdb_control',
                    result_count=count, truth_verified=True,
                    planning_and_estimation_seconds=estimate_seconds + native_planning,
                    estimation_and_bridge_seconds=estimate_seconds,
                    native_planning_seconds=native_planning, execution_seconds=execution,
                    total_seconds=estimate_seconds + native_planning + execution,
                    estimator_calls=len(estimates), sql=statement, physical_plan=physical,
                    injected_estimates=[dict(tables=list(k), estimate=v) for k, v in estimates.items()],
                    native_injection_trace=trace, physical_estimates_verified=verification,
                    native_trace_values_verified=trace_verified,
                    native_simplified_empty_result=simplified_empty,
                    native_engine=db.metadata)
        if context_audit is not None:
            result['original_context_subplan_audit'] = context_audit
        if hasattr(estimator, 'last_subplan_trace'):
            result['progressive_estimation'] = estimator.last_subplan_trace
        return result
    finally:
        db.install({})
