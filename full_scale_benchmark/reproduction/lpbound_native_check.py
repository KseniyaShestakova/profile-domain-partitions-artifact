"""Validate original native LpBound solver on freshly generated workload LPs.

This measures LP build/solve only. The inputs are query-specific and cannot be
counted as a reusable database synopsis or full online inference pipeline.
"""
import argparse
import csv
import json
import math
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / 'full_scale_benchmark/vendor/LpBound'
sys.path.insert(0, str(SOURCE / 'src'))
from lpbound.cpp_solver.lpbound_parallel.constraints import lbound_berge_all_constraints

p = argparse.ArgumentParser(description=__doc__)
p.add_argument('artifact', type=Path)
p.add_argument('--benchmark', choices=['stats','joblight'], default='stats')
p.add_argument('--normalize-directions', action='store_true', help='Orient zero-RHS Shannon inequalities as >=0, as required by the C++ builder')
args = p.parse_args()
artifact = args.artifact.resolve()
suffix = '_normalized' if args.normalize_directions else ''
inputs = artifact / ('native_inputs' + suffix)
outputs = artifact / ('native_results' + suffix)
inputs.mkdir(exist_ok=False)
outputs.mkdir(exist_ok=False)
start = time.perf_counter()
reference = json.loads((artifact / 'result.json').read_text())['rows']
for i in range(1, len(reference)+1):
    shannon, statistics, variables, objective = lbound_berge_all_constraints(str(artifact / 'lps') + '/', args.benchmark + '_full_estimations_' + str(i) + '.lp')
    if args.normalize_directions:
        for constraint in shannon.values():
            if constraint['rhs'] != 0 or constraint['lower_greater'] not in ('L', 'G'):
                raise ValueError('Unexpected constraint direction/RHS')
            if constraint['lower_greater'] == 'L':
                constraint['variables'] = {k: -v for k, v in constraint['variables'].items()}
                constraint['lower_greater'] = 'G'
    for name, value in [('shannon_optimized', shannon), ('query_stats_ineq', statistics),
                        ('query_vars', {v: k for k, v in variables.items()}), ('objective_function', objective)]:
        (inputs / (name + '_' + str(i) + '.json')).write_text(json.dumps(value))
conversion_seconds = time.perf_counter() - start
binary = Path(__file__).parent / 'lp_native/build/lpbound_artifact'
command = [str(binary), '--full-queries', '--input-dir', str(inputs), '--output-dir', str(outputs)]
with (outputs / 'run.log').open('w') as log:
    subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, check=True)
# Upstream's driver repeats this same input under several benchmark labels.
# Select only the output matching this invocation's workload identity.
with (outputs / f'runtimes_{args.benchmark}_lpbound_optimized_full_queries.txt').open() as stream:
    rows = list(csv.DictReader(stream))
reference = json.loads((artifact / 'result.json').read_text())['rows']
errors, times = [], []
for row in rows:
    i = int(row['query_id']) - 1
    estimate = 2 ** float(row['estimate'])
    errors.append(abs(estimate / reference[i]['estimate'] - 1))
    times.append((float(row['build_time']) + float(row['solve_time'])) / 1e6)
coverage = sorted({int(r['query_id']) for r in rows})
result = {'scope': 'Native LP construction and HiGHS solve ONLY; excludes SQL parsing, statistics lookup, Python LP generation, conversion, and JSON input loading',
    'normalized_zero_rhs_constraint_directions': args.normalize_directions,
    'command': command, 'queries': len(coverage), 'measured_runs': len(rows),
    'input_conversion_seconds': conversion_seconds,
    'max_relative_difference_from_python': max(errors),
    'mean_build_solve_ms': sum(times) / len(times),
    'native_output_precision_note': 'Upstream prints log2 estimates at limited decimal precision; exported LP coefficients are also rounded.',
    'coverage_complete': coverage == list(range(1, len(reference)+1)),
    'all_within_0_1_percent': all(e < .001 for e in errors)}
(outputs / 'validation.json').write_text(json.dumps(result, indent=2))
print(json.dumps(result, indent=2))
if not result['coverage_complete'] or not result['all_within_0_1_percent']:
    raise SystemExit('Native parity validation failed; do not use timings as a validated equivalent')
