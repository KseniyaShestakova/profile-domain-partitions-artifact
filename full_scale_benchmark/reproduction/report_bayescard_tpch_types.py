"""Summarize explicitly typed TPC-H BayesCard runs and retained C++ evidence."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BASE = ROOT / 'full_scale_benchmark/results/original_matrix_20261112/bayescard_explicit_types'


def main():
    selected = json.loads((ROOT / 'full_scale_benchmark/results/conditional_paper_sources.json').read_text())
    lines = ['# BayesCard with explicit TPC-H column types', '',
             'Original advanced-branch BayesCard, commit `9a0b6abf3041cd43dc7db22353993287344496f3`. '
             'The public attr_type argument receives a complete dictionary: numerical order dates are continuous '
             'at both scales; all remaining entries retain upstream default type detection. '
             'No upstream Python file was modified. Source files and saved model types were validated.', '',
             'Runs were sequential, with three CE and E2E repetitions and seed 17. '
             'CE is median inference latency; E2E is the average of per-query median times, including the shared '
             'join-order optimizer and DuckDB execution. Preprocessing includes schema/CSV transport, HDF/fanout '
             'preparation, relationship-model construction and serialization. State is serialized inference state '
             '(models, schema and transport), not peak memory. Accuracy uses successful CE queries.', '',
             'Both scales retain original failures on zero-based queries 48 and 52 '
             '(`TypeError: object of type NoneType has no len()`). No predictions are substituted. '
             'Existing C++ measurements are reused; speed-ups compare separate cohorts and are descriptive.', '']
    labels = {'bayescard': 'BayesCard: explicit types', 'block': 'Ours: Block',
              'workload_block': 'Ours: WA', 'conditional': 'Ours: CC'}
    evidence = {}
    for ds in ('tpch_0.01', 'tpch_0.1'):
        entry = selected[ds]
        assert 'bayescard_explicit_types' in entry['sources']['bayescard']['source']
        lines += [f'## {ds} (53 queries)', '',
                  '| Method | CE ms | Prep s | State MiB | q50 | q95 | Mean E2E ms | CE/E2E coverage |',
                  '|---|---:|---:|---:|---:|---:|---:|---|']
        for method, label in labels.items():
            m = entry['metrics'][method]
            values = [f'{m[k]:.3f}' for k in ('ce_ms', 'preprocessing_seconds', 'state_mib', 'q50', 'q95', 'e2e_ms')]
            lines.append('| ' + ' | '.join([label, *values, f"{m['ce_coverage']}/53; {m['e2e_coverage']}/53"]) + ' |')
        lines += ['', 'E2E speed-up = BayesCard time / C++ variant time, on 51 paired successful queries. Values above one favor C++.', '',
                  '| C++ variant | Geometric mean | Median | P95 |', '|---|---:|---:|---:|']
        for method in ('block', 'workload_block', 'conditional'):
            s = entry['speedups']['bayescard'][method]
            assert s['matched'] == 51
            lines.append('| ' + ' | '.join([labels[method], *[f'{s[k]:.3f}' for k in ('geometric_mean', 'median', 'p95')]]) + ' |')
        lines.append('')
        evidence[ds] = dict(sources={m: entry['sources'][m] for m in labels},
                           metrics={m: entry['metrics'][m] for m in labels},
                           speedups=entry['speedups']['bayescard'])
    (BASE / 'REPORT.md').write_text('\n'.join(lines) + '\n')
    (BASE / 'comparison.json').write_text(json.dumps(evidence, indent=2) + '\n')


if __name__ == '__main__':
    main()
