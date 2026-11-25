"""Measure full in-memory preprocessing, including native Preprocessor orchestration.

CSV/SQL ingestion, schema encoding, fixture I/O and training-query extraction are
outside the interval for both implementations. No native kernels run in Python
reference measurements. Use one dataset per invocation to release process memory.
"""
import argparse
import gc
import json
import struct
import subprocess
import tempfile
import time
from pathlib import Path
from build_paths import executable
import advanced_benchmark as bench  # sets single-thread limits before NumPy import
import numpy as np

ROOT = bench.ROOT
OUT = ROOT / 'cpp/benchmarks/full_preprocessing'
OUT.mkdir(exist_ok=True)


def training_filters(compiled, tables):
    training = {t: [] for t in tables}
    seen = {t: set() for t in tables}
    for qi, (atoms, _, _) in enumerate(compiled):
        if qi % 2:
            continue
        for t, _, _, preds in atoms:
            identity = tuple((c, op.__name__, str(v)) for c, op, v in preds)
            if preds and identity not in seen[t] and len(training[t]) < 24:
                training[t].append(preds)
                seen[t].add(identity)
    return training


def write_source(path, tables, domains, training):
    with path.open('wb') as f:
        def u(n): f.write(struct.pack('<Q', n))
        def name(s):
            b = s.encode(); u(len(b)); f.write(b)
        u(len(tables))
        for t, df in tables.items():
            name(t); u(len(df)); u(len(df.columns))
            for c in df:
                v = df[c].to_numpy(); valid = np.isfinite(v)
                integer = np.all(v[valid] == np.trunc(v[valid]))
                name(c); u(0 if integer else 1)
                np.where(valid, v, 0).astype('<i8' if integer else '<f8').tofile(f)
                valid.astype('u1').tofile(f)
        u(len(domains))
        for d, roles in domains.items():
            name(d); u(len(roles))
            for t, c in roles: name(t); name(c)
        u(len(training))
        for t, groups in training.items():
            name(t); u(len(groups))
            for group in groups:
                u(len(group))
                for c, op, value in group:
                    name(c); u(bench.OPS[op]); f.write(struct.pack('<d', float(value)))


def read_synopsis(path):
    with path.open('rb') as f:
        def u(): return struct.unpack('<Q', f.read(8))[0]
        def name(): return f.read(u()).decode()
        partitions = {}
        for _ in range(u()):
            d = name(); n = u(); k = u()
            partitions[d] = (np.fromfile(f, '<i8', n), np.fromfile(f, '<u4', n), np.fromfile(f, '<u8', k))
        samples = {}
        for _ in range(u()):
            t = name(); n = u(); population = u()
            a = {'__w': np.fromfile(f, '<f8', n)}
            for _ in range(u()):
                c = name(); kind = u()
                v = np.fromfile(f, '<i8' if kind == 0 else '<f8', n)
                valid = np.fromfile(f, 'u1', n).astype(bool)
                # Benchmark source projections are representable in float64.
                v = v.astype(float); v[~valid] = np.nan; a[c] = v
            samples[t] = a
        assert not f.read(1)
    return partitions, samples


def python_build(tables, domains, training, seed, sampling):
    stages = {}
    start = tick = time.perf_counter()
    def mark(stage):
        nonlocal tick
        now = time.perf_counter()
        stages[stage] = stages.get(stage, 0.) + now - tick
        tick = now
    # Same logical input contract as native full, unweighted TableSample validation.
    for df in tables.values():
        for c in df:
            assert not np.isinf(df[c].to_numpy()).any()
    mark('validation')
    features, _ = bench.ref.features(tables, domains)
    mark('profiles_including_keys')
    partitions = {}
    for d, (keys, D, P) in features.items():
        labels, _, _ = bench.portable.fit(D, P, K=64, preserve=True, protect=False)
        partitions[d] = (keys, labels, np.bincount(labels))
    del features
    mark('partition_fit')
    samples = {}
    for ti, t in enumerate(sorted(tables)):
        df = tables[t]; n = len(df); budget = min(n, 8192)
        full = {c: df[c].to_numpy() for c in df}
        # Census tables skip unnecessary block/context planning in both versions.
        blocks = []
        if budget < n:
            for d, roles in domains.items():
                keys, labels, _ = partitions[d]
                for tt, c in roles:
                    if tt != t: continue
                    v = full[c]; valid = np.isfinite(v)
                    b = np.full(n, -1, np.int32)
                    b[valid] = labels[np.searchsorted(keys, v[valid])]
                    blocks.append(b)
        B = np.column_stack(blocks) if blocks else np.empty((n, 0), np.int32)
        mark('block_encoding')
        signature = np.zeros(n, np.uint32)
        if budget < n:
            for bit, group in enumerate(training[t]):
                mask = np.ones(n, bool)
                for c, op, value in group:
                    v = full[c]; mask &= np.isfinite(v) & op(v, value)
                signature |= mask.astype(np.uint32) << bit
            _, signature = np.unique(signature, return_inverse=True)
        mark('sampling_context')
        if sampling == 'portable':
            ids, weights, *_ = bench.portable.sample(B, signature, budget, seed + 1009*ti)
            mark('sampling_plan_draw')
            a = {c: np.ascontiguousarray(v[ids]) for c, v in full.items()}
            a['__w'] = weights
            mark('materialization')
        else:
            plan = bench.study.group_plan(list(B.T), signature, budget) if budget < n else None
            mark('sampling_plan')
            a = bench.study.draw(full, plan, budget, np.random.default_rng(seed + 1009*ti))
            mark('sampling_draw_materialization')
        samples[t] = a
    for keys, labels, counts in partitions.values():
        assert np.all(keys[1:] > keys[:-1])
        assert np.array_equal(np.bincount(labels, minlength=len(counts)), counts)
    for t, a in samples.items():
        assert len(a['__w']) == min(len(tables[t]), 8192)
        assert np.isfinite(a['__w']).all() and (a['__w'] > 0).all()
        assert np.isclose(a['__w'].sum(), len(tables[t]), rtol=1e-12)
        for c, v in a.items(): assert len(v) == len(a['__w']) and not np.isinf(v).any()
    mark('validation')
    stages['total'] = time.perf_counter() - start
    return partitions, samples, stages


def run(name, repeats, seed):
    start = time.perf_counter()
    tables, domains, queries, compiled, *_ = bench.study.load(name)
    load_seconds = time.perf_counter()-start
    training = training_filters(compiled, tables)
    result = dict(dataset=name, source_rows={t: len(df) for t, df in tables.items()},
                  source_columns={t: list(df) for t, df in tables.items()}, K=64, rows_per_table=8192,
                  seed=seed, load_seconds_excluded=load_seconds, runs={},
                  configuration='degree_preserved; workload_block; square-root allocation',
                  scope='Complete in-memory build. Input loading/encoding, training-query extraction, fixture transfer, and output serialization excluded. No inference block cache constructed by either pipeline; raw sampled join keys retained.')
    print('LOADED', name, result['source_rows'], flush=True)
    with tempfile.TemporaryDirectory(prefix='cardest_preprocess_') as temporary:
        source = Path(temporary)/'source.bin'; output = Path(temporary)/'synopsis.bin'
        write_source(source, tables, domains, training)
        # Separate process: source conversion/loading and process startup are not timed.
        child = subprocess.run([str(executable('cardest_preprocess_benchmark')),
                                str(source), str(output), str(repeats), str(seed)],
                               text=True, capture_output=True, check=True)
        result['runs']['cpp'] = [json.loads(line) for line in child.stdout.splitlines()]
        cpp_maps, cpp_samples = read_synopsis(output)
        print('CPP', name, result['runs']['cpp'], flush=True)
        for method in ('portable', 'numpy'):
            runs = []
            for repeat in range(-1, repeats):
                gc.collect()
                maps, sample, timing = python_build(tables, domains, training, seed, method)
                runs.append(dict(repeat=repeat, **timing))
                for d in maps:
                    for a, b in zip(maps[d], cpp_maps[d]):
                        assert np.array_equal(a, b), ('partition', name, d)
                if method == 'portable':
                    for t in sample:
                        for c in sample[t]:
                            assert np.array_equal(sample[t][c], cpp_samples[t][c], equal_nan=True), ('sample', name, t, c)
                print('PYTHON', name, method, repeat, timing, flush=True)
                del maps, sample
            result['runs']['python_'+method] = runs
        result['partition_parity'] = True
        result['portable_sample_value_weight_order_parity'] = True
        result['numpy_sampling_note'] = 'Same fitted partitions/allocation policy; historical vectorized NumPy RNG has different draws, so its synopsis is not identical.'
    result['medians'] = {method: {stage: float(np.median([r.get(stage, 0.) for r in runs if r['repeat'] >= 0]))
                                 for stage in runs[-1] if stage != 'repeat'}
                         for method, runs in result['runs'].items()}
    (OUT/(name+'.json')).write_text(json.dumps(result, indent=2))
    print('DONE', name, result['medians'], flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('dataset', choices=['stats','financial','imdb_1pct','imdb_full','tpch_0.01','tpch_0.1','tpcds'])
    parser.add_argument('--repeats', type=int, default=3)
    parser.add_argument('--seed', type=int, default=17)
    args = parser.parse_args()
    run(args.dataset, args.repeats, args.seed)
