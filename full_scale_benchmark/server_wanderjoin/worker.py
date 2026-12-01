"""Use the original native measurement harness with an explicit walk budget."""
import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT/'full_scale_benchmark/server_native_duckdb'),
                str(ROOT/'full_scale_benchmark'), str(ROOT/'full_scale_benchmark/reproduction')]


def make_model(job, tables, domains, queries, directory, config, stack, record, manifest):
    from xdb_common import XDB
    from xdb_server import server
    budget = job['configuration']['wanderjoin_budget_ms']
    if budget not in (1, 10):
        raise ValueError('Unexpected supplemental budget')
    dsn = stack.enter_context(server(directory))
    return XDB(tables, domains, {}, directory, config, dsn=dsn,
               budget_ms=budget, initial_samples=100)


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('--job', type=Path, required=True)
    p.add_argument('--attempt', type=Path, required=True)
    a = p.parse_args()
    import harness
    from protocol import save
    job = json.loads(a.job.read_text())
    manifest = json.loads(Path(os.environ['CARDEST_NATIVE_MANIFEST']).read_text())
    harness.direct_model = make_model
    code = harness.run(argparse.Namespace(method='wanderjoin'), job, manifest, a.attempt)
    result = a.attempt/'measurement/result.json'
    data = json.loads(result.read_text())
    data['source_method'] = 'wanderjoin'
    data['method'] = 'wanderjoin_%dms' % job['configuration']['wanderjoin_budget_ms']
    data['configuration'] = dict(data['configuration'],
        wanderjoin_budget_ms=job['configuration']['wanderjoin_budget_ms'], initial_samples=100)
    save(result, data)
    raise SystemExit(code)
