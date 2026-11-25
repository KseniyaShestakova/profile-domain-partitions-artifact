"""Validate and summarize the native partition ablation; emit paper tables."""
import argparse
import hashlib
import json
import math
import statistics
import struct
from pathlib import Path
import numpy as np
from partition_ablation import STRATEGIES
from write_paper_results import DATASETS, executions, num, table

NAMES = dict(zip(STRATEGIES, ['Frequency', 'Plain spectral', 'Degree-preserving', 'Heavy-key-protected', 'Higher-rank (32)']))


def synopsis_dimensions(path):
    """Read only headers of the local-host benchmark synopsis, skipping arrays."""
    with path.open('rb') as stream:
        def integer():
            return struct.unpack('=Q', stream.read(8))[0]
        def name():
            return stream.read(integer()).decode()
        partitions, samples = {}, {}
        for _ in range(integer()):
            domain, keys, blocks = name(), integer(), integer()
            partitions[domain] = dict(keys=keys, blocks=blocks)
            stream.seek(keys * (8 + 4) + blocks * 8, 1)
        for _ in range(integer()):
            table_name, rows, population = name(), integer(), integer()
            samples[table_name] = dict(rows=rows, population=population)
            stream.seek(rows * 8, 1)
            for _ in range(integer()):
                name()
                kind = integer()
                assert kind in (0, 1)
                stream.seek(rows * 9, 1)
        assert stream.tell() == path.stat().st_size, path
    assert all(v['blocks'] <= 64 for v in partitions.values())
    assert all(v['rows'] <= min(8192, v['population']) for v in samples.values())
    return dict(partitions=partitions, samples=samples)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', required=True)
    parser.add_argument('--tex', required=True)
    args = parser.parse_args()
    root = Path(args.input).resolve()
    records = []
    lines = [r'\clearpage', r'\onecolumn', r'\section{Partition-Strategy Ablation}',
             r'\label{sec:partition-ablation}', r'\input{block_point_partition_protocol.tex}']
    report = ['# Native C++ partition ablation', '',
              'CE: median query latency (three timed calls); preprocessing: one full adapter build; state: serialized synopsis; E2E: mean planning + execution on successful queries.',
              'Budget: up to 64 blocks/domain and 8192 sampled rows/table; seed 17; workload-block sampling. Actual rows can change with partitions. One E2E execution/query. See the paper protocol for limitations.', '']
    for ds, title, total in DATASETS:
        data = {}
        for strategy in STRATEGIES:
            path = root / strategy / ds / 'ours/result.json'
            d = json.loads(path.read_text())
            assert d['status'] in ('complete', 'partial_execution_failures'), (path, d['status'])
            assert len(d['rows']) == total and d['summary']['succeeded'] == total, path
            assert d['metrics']['partition_strategy'] == strategy
            assert d['configuration']['preprocess_repeats'] == 0
            data[strategy] = d
        assert len({d['workload_sha256'] for d in data.values()}) == 1
        assert len({d['metrics']['serialized_state_bytes'] for d in data.values()}) == 1, (ds, 'Unequal serialized budgets')
        baseline = executions(data['degree_preserved'])
        rows, speeds, details = [], [], []
        report += ['## ' + title, '', '| Strategy | CE ms | Prep s | State MiB | q50 | q95 | Mean E2E ms |', '|---|---:|---:|---:|---:|---:|---:|']
        for strategy, d in data.items():
            m, s = d['metrics'], d['summary']
            et = executions(d)
            held = [r['qerror'] for r in d['rows'] if r['index'] % 2]
            values = [s['median_estimation_ms'], m['adapter_build_wall_seconds'], m['serialized_state_bytes']/2**20,
                      s['median_qerror'], s['p95_qerror'], 1000*statistics.mean(et.values())]
            rows.append(' & '.join([NAMES[strategy], *map(num, values)]) + r' \\')
            report.append('| ' + ' | '.join([NAMES[strategy], *map(num, values)]) + ' |')
            matched = sorted(et.keys() & baseline.keys())
            ratios = [et[i]/baseline[i] for i in matched]
            speed = [statistics.mean(ratios), math.exp(statistics.mean(map(math.log, ratios))), *np.quantile(ratios,[.5,.95,.99])]
            speeds.append(' & '.join([NAMES[strategy], str(len(matched)), *map(num,speed)]) + r' \\')
            stages = m['preprocessing_stages'][0]
            details.append(' & '.join([NAMES[strategy], num(stages['total']), *map(num,np.quantile(held,[.5,.95])), num(m.get('runtime_encoded_cache_bytes',0)/2**20)]) + r' \\')
            path = root / strategy / ds / 'ours/result.json'
            records.append(dict(dataset=ds,strategy=strategy,source=str(path),sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                                synopsis_dimensions=synopsis_dimensions(path.parent/'synopsis.bin'),
                                coverage=total,execution_coverage=len(et),paired_coverage=len(matched),metrics=values,paired_variant_over_degree_speedups=list(map(float,speed)),
                                heldout_q50=float(np.median(held)),heldout_q95=float(np.quantile(held,.95)),
                                native_stages=stages,runtime_cache_bytes=m.get('runtime_encoded_cache_bytes')))
        lines += [r'\clearpage', rf'\subsection{{{title}: partition ablation}}',
                  f'All {total} queries have cardinality estimates for every variant. Successful E2E executions: '+
                  '; '.join(NAMES[s]+f' {len(executions(d))}/{total}' for s,d in data.items())+'. Means exclude failed or timed-out executions.']
        lines += table(f'{title}: five metrics at the same configured budget. CE is the median per-query estimation time; E2E is the arithmetic mean.',
                       'tab:partition-'+ds,'lrrrrrr',r'Partition & CE (ms) & Prep. (s) & State (MiB) & $q_{50}$ & $q_{95}$ & E2E mean (ms)', rows)
        lines += table(f'{title}: paired E2E ratios (variant/degree-preserving). Values above one favor degree preservation.',
                       'tab:partition-speed-'+ds,'lrrrrrr',r'Partition & Paired $n$ & A-mean & G-mean & Median & P95 & P99',speeds)
        lines += table(f'{title}: native build time, odd-index held-out accuracy, and additional encoded runtime cache (excluded from serialized state).',
                       'tab:partition-detail-'+ds,'lrrrr',r'Partition & Native prep. (s) & Held-out $q_{50}$ & Held-out $q_{95}$ & Cache (MiB)',details)
        report += ['', 'Successful E2E coverage: '+ '; '.join(NAMES[s]+f' {len(executions(d))}/{total}' for s,d in data.items()), '']
    lines += [r'\clearpage', r'\twocolumn', r'\input{block_point_partition_discussion.tex}']
    Path(args.tex).write_text('\n'.join(lines)+'\n')
    (root/'report.md').write_text('\n'.join(report)+'\n')
    (root/'summary.json').write_text(json.dumps(records,indent=2)+'\n')
    print('Validated',len(records),'runs')


if __name__ == '__main__':
    main()
