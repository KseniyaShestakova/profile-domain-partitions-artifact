"""Original XDB Wander Join on common workloads, including index/storage costs.

Our workloads are COUNT equijoins; SUM(1) is the equivalent online aggregate.
Budget/initial-sample settings are explicit experimental parameters, not a claim
to match the original paper's TPC-H scale or time budgets.
"""
import argparse
import hashlib
import io
from pathlib import Path
import sys
import time
import uuid

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
from common import DATASETS, quote, sql
import run_one
from xdb_server import server


class XDB:
    def __init__(self, tables, domains, training, directory, config, dsn, budget_ms, initial_samples):
        import psycopg2
        self.db = psycopg2.connect(dsn)
        self.db.autocommit = True
        self.budget_ms, self.initial_samples = budget_ms, initial_samples
        self.schema = 'cardest_' + uuid.uuid4().hex[:12]
        keys = {(t, c) for roles in domains.values() for t, c in roles}
        columns = sum(len(df.columns) for df in tables.values())
        start = time.perf_counter()
        with self.db.cursor() as cursor:
            cursor.execute('CREATE SCHEMA ' + self.schema)
            cursor.execute('SET search_path=' + self.schema)
            for table, frame in tables.items():
                definition = ','.join(quote(c) + ' DOUBLE PRECISION' for c in frame.columns)
                # XDB needs a primary index for uniform starting-row sampling.
                # Charge this additional row identifier and its index to XDB.
                cursor.execute('CREATE TABLE ' + quote(table) + ' (__sample_rowid BIGSERIAL PRIMARY KEY,' + definition + ')')
                for begin in range(0, len(frame), 100000):
                    buf = io.StringIO()
                    frame.iloc[begin:begin+100000].to_csv(buf, header=False, index=False, na_rep='\\N')
                    buf.seek(0)
                    cursor.copy_expert('COPY ' + quote(table) + '(' + ','.join(quote(c) for c in frame.columns) + ") FROM STDIN WITH (FORMAT CSV, NULL '\\N')", buf)
            ingestion = time.perf_counter() - start
            start = time.perf_counter()
            for table, column in sorted(keys):
                cursor.execute('CREATE INDEX ON ' + quote(table) + '(' + quote(column) + ')')
            cursor.execute('ANALYZE')
            indexing = time.perf_counter() - start
            start = time.perf_counter()
            for table in tables:
                cursor.execute('SCAN ' + quote(table))
            cursor.execute("SELECT indexname FROM pg_indexes WHERE schemaname=%s", (self.schema,))
            for (index,) in cursor.fetchall():
                cursor.execute('SCAN ' + quote(index))
            warming = time.perf_counter() - start
            cursor.execute("SELECT sum(pg_total_relation_size(c.oid)),sum(pg_indexes_size(c.oid)) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname=%s AND c.relkind='r'", (self.schema,))
            total_bytes, index_bytes = cursor.fetchone()
        self.metrics = dict(preprocessing_seconds=ingestion+indexing,
            ingestion_seconds=ingestion, index_build_and_analyze_seconds=indexing,
            buffer_warmup_seconds=warming, serialized_state_bytes=int(total_bytes),
            index_bytes=int(index_bytes), state_size_kind='XDB retained heap tables + indexes; includes generated primary row IDs',
            implementation='Authors XDB sigmod16_stable commit 8e9dc8c35b0792c01fe477232a0837a9eb70d32c + documented NULL-runtime-key rejected-walk fix',
            patch_sha256=hashlib.sha256((Path(__file__).parent / 'patches/xdb_null_join_key.patch').read_bytes()).hexdigest(),
            budget_ms=budget_ms, initial_samples=initial_samples, confidence_percent=95,
            input_representation='Common numeric IR columns as float8; original typed-schema reproduction is a separate track',
            schema=self.schema, columns=columns,
            timing_scope='SQL serialization + XDB planning, initial walk-order sampling, time-budgeted walks and result transfer; buffers prewarmed')

    def estimate(self, query):
        statement = sql(query).replace('SELECT COUNT(*)', 'SELECT ONLINE SUM(1)', 1)
        statement += ' WITHTIME {} CONFIDENCE 95 REPORTINTERVAL {} INITSAMPLE {}'.format(self.budget_ms, self.budget_ms, self.initial_samples)
        with self.db.cursor() as cursor:
            cursor.execute(statement)
            rows = cursor.fetchall()
        estimates = [row[4] for row in rows if row[4] is not None]
        if not estimates:
            raise RuntimeError('XDB returned no estimate within budget')
        return float(estimates[-1])

    def close(self):
        self.db.close()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('dataset', choices=DATASETS)
    p.add_argument('--output', type=Path, required=True)
    p.add_argument('--budget-ms', type=int, default=100)
    p.add_argument('--initial-samples', type=int, default=100)
    p.add_argument('--limit', type=int, default=0)
    p.add_argument('--skip-execution', action='store_true')
    p.add_argument('--execution-repeats', type=int, default=1)
    args = p.parse_args()
    if args.budget_ms < 1 or args.initial_samples < 1:
        p.error('sampling budgets must be positive')
    args.output.mkdir(parents=True, exist_ok=False)
    with server(args.output) as dsn:
        run_one.adapter = lambda method: lambda *a: XDB(*a, dsn=dsn, budget_ms=args.budget_ms, initial_samples=args.initial_samples)
        settings = argparse.Namespace(dataset=args.dataset, method='wanderjoin', output=str(args.output),
            repeats=3, execution_repeats=args.execution_repeats, query_timeout=60.,
            limit=args.limit, skip_execution=args.skip_execution, allow_inference_policy_change=False,
            reuse_result=None, walks=1000, seed=17, training_rows=100000)
        status = run_one.run(settings)
    raise SystemExit(status)


if __name__ == '__main__':
    main()
