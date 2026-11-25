"""Verify and extract common full queries from PRICE's full+subplan workloads.

This is an accuracy check using published statistics/PG inputs, not an online
five-metric result. Ground-truth snapshot discrepancies remain explicit.
"""
from datetime import datetime, timezone
import argparse
from decimal import Decimal
import json
from pathlib import Path
import re
import sqlglot
from sqlglot import exp
import numpy as np

from repro_paths import location, artifact_path, settings, resolve, configure
configure()
ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / 'full_scale_benchmark/vendor/PRICE'
RESULT = location('price_checkpoint')


def fingerprint(text, date_offset=0):
    tree = sqlglot.parse_one(text)
    aliases = {t.alias_or_name.lower(): t.name.lower() for t in tree.find_all(exp.Table)}
    if len(set(aliases.values())) != len(aliases):
        raise ValueError('Self joins need distinct relation identities')
    parent, filters = {}, []
    def col(value):
        return (aliases[value.table.lower()], value.name.lower())
    def root(k):
        parent.setdefault(k, k)
        if parent[k] != k:
            parent[k] = root(parent[k])
        return parent[k]
    def condition(node):
        if isinstance(node, exp.Paren):
            return condition(node.this)
        if isinstance(node, exp.And):
            condition(node.this); condition(node.expression); return
        left, right = node.this, node.expression
        if not isinstance(left, exp.Column):
            raise ValueError('Unexpected predicate form')
        if isinstance(right, exp.Column):
            if not isinstance(node, exp.EQ):
                raise ValueError('Non-equijoin')
            a, b = root(col(left)), root(col(right))
            parent[a] = b
        else:
            while isinstance(right, (exp.Cast, exp.Paren)):
                right = right.this
            if isinstance(right, exp.Literal) and right.is_string:
                value = Decimal(str(datetime.strptime(right.this, '%Y-%m-%d %H:%M:%S').replace(tzinfo=timezone.utc).timestamp()+date_offset))
            else:
                value = Decimal(right.sql())
            filters.append((*col(left), node.key, str(value.normalize())))
    condition(tree.args['where'].this)
    groups = {}
    for k in parent:
        groups.setdefault(root(k), []).append(k)
    return (sorted(aliases.values()), sorted(sorted(v) for v in groups.values()), sorted(filters))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--artifact', type=Path, default=RESULT)
    parser.add_argument('--datasets', nargs='+', choices=['stats', 'imdb'], default=['stats', 'imdb'])
    args = parser.parse_args()
    artifact = args.artifact.resolve()
    manifest = json.loads((artifact / 'manifest.json').read_text())
    output = {'scope': __doc__, 'datasets': {}, 'checkpoint_manifest': str(artifact / 'manifest.json'),
              'statistics_kind': 'source_override' if manifest.get('source_directory') and Path(manifest['source_directory']).resolve() != SOURCE else 'published'}
    for name, labels in [('stats', ROOT/'real_ce_benchmark/results.json'), ('imdb', ROOT/'imdb_full_study/queries.json')]:
        if name not in args.datasets:
            continue
        truth = json.loads(labels.read_text())
        truth = truth['rows'] if isinstance(truth, dict) else truth
        all_rows = json.loads((artifact / (name+'.json')).read_text())['queries']
        by_line = {r['line']: r for r in all_rows}
        selected = []
        for number, line in enumerate((SOURCE / 'datas/workloads/test' / name / 'workloads.sql').read_text().splitlines(), 1):
            tag = re.search(r'@(\d+)-0@', line)
            if not tag:
                continue
            index = int(tag.group(1))
            sql, published_truth, *_ = line.split('||')
            matched = fingerprint(sql) == fingerprint(truth[index]['sql'], -28800 if name == 'stats' else 0)
            if not matched:
                raise ValueError(('Different full query', name, index))
            row = by_line[number]
            estimate, target = max(row['estimate'], 1), max(truth[index]['truth'], 1)
            selected.append({'index': index, 'source_line': number, 'estimate': row['estimate'],
                'truth': truth[index]['truth'], 'published_truth': float(published_truth),
                'qerror': max(estimate/target, target/estimate), 'sql_equivalence_verified': True})
        if sorted(r['index'] for r in selected) != list(range(len(truth))):
            raise ValueError('Missing or duplicate common full queries')
        output['datasets'][name] = {'queries': len(selected), 'truth_snapshot_mismatches': [r['index'] for r in selected if r['truth'] != r['published_truth']],
            'timestamp_encoding': 'Published STATS epoch values are UTC epoch minus 8 hours; accounted for in SQL equivalence check' if name == 'stats' else None,
            'qerror_quantiles_common_clamp_one': {str(p): float(np.quantile([r['qerror'] for r in selected], p)) for p in [.5, .95, .99]},
            'rows': selected, 'preprocessing_seconds': None, 'online_latency_seconds': None, 'e2e_seconds': None}
    path = artifact / 'verified_common_full_queries.json'
    path.write_text(json.dumps(output, indent=2))
    print(json.dumps({k: {x: v for x, v in d.items() if x != 'rows'} for k, d in output['datasets'].items()}, indent=2))


if __name__ == '__main__':
    main()
