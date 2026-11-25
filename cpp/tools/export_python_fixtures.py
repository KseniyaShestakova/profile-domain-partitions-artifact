"""Export the exact Python partitions, sample rows, weights and prepared queries.

Run from any directory with the repository's bc-env Python. No baseline code
or historical result is modified. The fixture format is documented in README.
"""
import os
for variable in ['OPENBLAS_NUM_THREADS', 'OMP_NUM_THREADS', 'MKL_NUM_THREADS']:
    os.environ[variable] = '1'
import hashlib
import json
import sys
from pathlib import Path
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'reusable_ce'))
import experiment as reference

OUT = ROOT / 'cpp/fixtures'
OPS = {np.equal: 0, np.not_equal: 1, np.less: 2, np.less_equal: 3,
       np.greater: 4, np.greater_equal: 5}

def quoted(value):
    return json.dumps(value)

def write_query(stream, compiled):
    factors, domains, _ = compiled
    stream.write(f'{len(domains)} {len(factors)}\n')
    stream.write(' '.join(map(quoted, domains)) + '\n')
    for table, keys, axes, predicates in factors:
        stream.write(f'{quoted(table)} {len(keys)} {len(predicates)}\n')
        for key, axis in zip(keys, axes):
            stream.write(f'{quoted(key)} {axis}\n')
        for column, op, value in predicates:
            if isinstance(value, np.datetime64):
                kind, value = 'I', int(value.astype('datetime64[us]').astype(np.int64))
            else:
                kind, value = 'F', float(value)
            stream.write(f'{quoted(column)} {OPS[op]} {kind} {value}\n')

def exact_star(compiled, sample):
    """Independent Python exact-key weighted join, matching the existing control."""
    keys = values = None
    for table, columns, _, predicates in compiled[0]:
        assert len(columns) == 1
        data = sample[table]
        mask = np.isfinite(data[columns[0]])
        for column, op, value in predicates:
            mask &= op(data[column], value)
        current, inverse = np.unique(data[columns[0]][mask], return_inverse=True)
        counts = np.bincount(inverse, weights=data['__w'][mask])
        if keys is None:
            keys, values = current, counts
        else:
            keys, left, right = np.intersect1d(keys, current, return_indices=True)
            values = values[left] * counts[right]
    return float(values.sum())

def main():
    OUT.mkdir(exist_ok=True)
    reference.K, reference.HEAD = 256, 64
    rows = json.loads((ROOT / 'real_ce_benchmark/results.json').read_text())['rows']
    previous = json.loads((ROOT / 'small_scale_study/points.json').read_text())['configs']
    configs = {c['seed']: c for c in previous if c['K'] == 256 and c['budget'] == 8192 and c['kind'] == 'stratified_types'}
    tables, sizes, _ = reference.prepare()
    tables = {name: tables[name] for name in configs[17]['synopsis']['counts']}
    partitions = {domain: {} for domain in sizes}
    for table, arrays in tables.items():
        for column, values in arrays.items():
            if column.startswith('__b_'):
                original = column[4:]
                domain = reference.bm.DOM[table.lower(), original.lower()]
                for value, block in zip(arrays[original], values):
                    if block >= 0:
                        assert float(value).is_integer()
                        key = int(value)
                        assert key not in partitions[domain] or partitions[domain][key] == int(block)
                        partitions[domain][key] = int(block)
    for domain, mapping in partitions.items():
        assert np.array_equal(np.bincount(list(mapping.values()), minlength=256), sizes[domain])
    compiled = [reference.compile_query(row['sql']) for row in rows]
    manifest = {'seeds': [], 'rtol': 1e-8, 'atol': 1e-6,
                'description': 'Original partitions and sampled rows; block estimates checked against preview; exact-key stars independently joined in Python.'}
    for seed in [17, 29, 43]:
        sample, metadata = reference.sample(tables, 8192, 'stratified_types', seed)
        path = OUT / f'synopsis_{seed}.txt'
        with path.open('w') as stream:
            stream.write(f'CARDEST_SYNOPSIS_V1\n{len(partitions)}\n')
            for domain, mapping in partitions.items():
                stream.write(f'{quoted(domain)} {len(sizes[domain])} {len(mapping)}\n')
                stream.write(' '.join(str(int(v)) for v in sizes[domain]) + '\n')
                for key, block in sorted(mapping.items()):
                    stream.write(f'{key} {block}\n')
            stream.write(f'{len(sample)}\n')
            for table, data in sample.items():
                columns = [c for c in data if not c.startswith('__')]
                stream.write(f'{quoted(table)} {len(data["__w"])} {metadata["counts"][table]["population"]} {len(columns)}\n')
                stream.write(' '.join(repr(float(v)) for v in data['__w']) + '\n')
                for column in columns:
                    values = data[column]
                    dates = np.issubdtype(values.dtype, np.datetime64)
                    valid = ~np.isnat(values) if dates else np.isfinite(values)
                    integer = dates or bool(np.all(values[valid] == np.trunc(values[valid])))
                    numbers = values.astype('datetime64[us]').astype(np.int64) if dates else values
                    stream.write(f'{quoted(column)} {"I" if integer else "F"}\n')
                    for value, ok in zip(numbers, valid):
                        numeric = (int(value) if integer else float(value)) if ok else 0
                        stream.write(f'{int(ok)} {numeric}\n')
        queries = []
        for i, query in enumerate(compiled):
            expected = reference.predict(query, sample, sizes)[0]
            assert np.isclose(expected, configs[seed]['rows'][i]['estimate'], rtol=1e-8, atol=1e-6)
            queries.append((f'block_{i}', 0, expected, query))
            if len(query[1]) == 1:
                queries.append((f'exact_{i}', 1, exact_star(query, sample), query))
        query_path = OUT / f'queries_{seed}.txt'
        with query_path.open('w') as stream:
            stream.write(f'CARDEST_QUERIES_V1\n{len(queries)}\n')
            for identifier, mode, expected, query in queries:
                stream.write(f'{quoted(identifier)} {mode} {expected!r}\n')
                write_query(stream, query)
        manifest['seeds'].append({'seed': seed, 'comparisons': len(queries), 'sample': metadata,
                                  'files': {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in [path, query_path]}})
        print('exported', seed, len(queries), 'comparisons', flush=True)
    (OUT / 'manifest.json').write_text(json.dumps(manifest, indent=2))

if __name__ == '__main__':
    main()
