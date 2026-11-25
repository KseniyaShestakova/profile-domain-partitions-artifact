"""Check whether the one audited title-year difference explains six counts.

Run under the shared machine lock. Only temporary views are created; neither
the canonical database nor the native PostgreSQL import is changed.
"""
import argparse
import json
from pathlib import Path
import sys
import duckdb
import sqlglot
from sqlglot import exp

ROOT = Path(__file__).resolve().parents[2]
p = argparse.ArgumentParser(description=__doc__)
p.add_argument('artifact', type=Path)
args = p.parse_args()
path = args.artifact / 'count_audit.json'
audit = json.loads(path.read_text())
data = audit['datasets']['imdb']
differences = data['title_year_import_differences']
assert differences == [dict(id=2522636, raw_postgresql_year=2010, canonical_year=None)], differences
rows = {r['index']: r for r in json.loads((args.artifact / 'imdb/result.json').read_text())['rows']}
c = duckdb.connect(str(ROOT / 'imdb_full_study/data/imdb_full.duckdb'), read_only=True)
c.execute('SET threads=1')
c.execute('CREATE TEMP VIEW price_native_title AS SELECT id,kind_id,CASE WHEN id=2522636 THEN 2010.0 ELSE production_year END AS production_year FROM title')
checks = []
for discrepancy in data['count_discrepancies']:
    row = rows[discrepancy['index']]
    canonical = int(c.execute(row['sql']).fetchone()[0])
    tree = sqlglot.parse_one(row['sql'])
    for table in tree.find_all(exp.Table):
        if table.name.lower() == 'title':
            table.set('this', exp.to_identifier('price_native_title'))
    changed = int(c.execute(tree.sql()).fetchone()[0])
    check = dict(index=row['index'], canonical_count=canonical, common_truth=row['common_truth'],
                 canonical_count_with_only_one_year_restored=changed,
                 uninjected_postgresql_count=discrepancy['uninjected_result_count'],
                 canonical_matches_stored_truth=canonical == row['common_truth'],
                 one_title_year_explains_entire_difference=changed == discrepancy['uninjected_result_count'])
    checks.append(check)
    print(check, flush=True)
c.close()
assert all(r['canonical_matches_stored_truth'] and r['one_title_year_explains_entire_difference'] for r in checks)
data['import_diagnosis'] = dict(scope=__doc__, title_id=2522636, raw_year=2010, canonical_year=None, checks=checks,
                              conclusion='All six count mismatches are fully explained by one production_year NULL in the canonical database. PRICE injection preserves the native raw-import result. Neither database was modified.')
temporary = path.with_suffix('.tmp')
temporary.write_text(json.dumps(audit, indent=2) + '\n')
temporary.replace(path)
