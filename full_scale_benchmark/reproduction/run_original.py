"""Run published artifact CLIs in an isolated copy with auditable stage timing.

No renamed schema, reduced training sample, or custom cardinality adapter is
installed. A failing upstream stage remains a failure in the manifest.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]


def recipes(method, source, output, data, python):
    """Commands transcribed from the pinned upstream README, using local paths."""
    model = output / 'models'
    hdf = output / 'hdf'
    model.mkdir(exist_ok=True)
    hdf.mkdir(exist_ok=True)
    if method == 'factorjoin':
        if data is None:
            data = ROOT / 'real_ce_benchmark/data'
        # Upstream conversion overwrites CSVs, so always copy source data.
        copied = output / 'data'
        if not copied.exists():
            copied.mkdir()
            for path in data.glob('*.csv'):
                shutil.copy2(path, copied / path.name)
        prefix = [python, 'run_experiment.py', '--dataset', 'stats']
        return [
            ('preprocess', prefix + ['--preprocess_data', '--data_folder', str(copied)]),
            ('train', prefix + ['--generate_models', '--data_path', str(copied / '{}.csv'), '--model_path', str(model), '--n_dim_dist', '2', '--n_bins', '200', '--bucket_method', 'greedy']),
            ('infer', prefix + ['--evaluate', '--model_path', str(model / 'model_stats_greedy_200.pkl'), '--query_file_location', str(ROOT / 'real_ce_benchmark/archived/stats_CEB_sub_queries.sql'), '--save_folder', str(model)]),
        ]
    if data is None:
        raise ValueError('--data must point to the original, headerless full IMDb CSV directory')
    if method == 'bayescard':
        prefix = [python, 'run_experiment.py', '--dataset', 'imdb']
        return [
            ('preprocess', prefix + ['--generate_hdf', '--csv_path', str(data), '--hdf_path', str(hdf)]),
            ('train', prefix + ['--generate_models', '--hdf_path', str(hdf), '--model_path', str(model), '--learning_algo', 'chow-liu', '--max_parents', '1', '--sample_size', '200000']),
            ('infer', prefix + ['--evaluate_cardinalities', '--model_path', str(model), '--query_file_location', str(source / 'Benchmark/IMDB/job-light.sql'), '--learning_algo', 'chow-liu', '--max_parents', '1', '--infer_algo', 'exact-jit']),
        ]
    prefix = [python, 'maqp.py', '--dataset', 'imdb-light']
    rdc = model / 'pairwise_rdc.pkl'
    ensemble = model / 'ensemble_join_3_budget_5_10000000.pkl'
    return [
        ('preprocess', prefix + ['--generate_hdf', '--csv_seperator', ',', '--csv_path', str(data), '--hdf_path', str(hdf), '--max_rows_per_hdf_file', '100000000']),
        ('rdc_samples', prefix + ['--generate_sampled_hdfs', '--hdf_path', str(hdf), '--max_rows_per_hdf_file', '100000000', '--hdf_sample_size', '10000']),
        ('train', prefix + ['--generate_ensemble', '--samples_per_spn', '10000000', '10000000', '1000000', '1000000', '1000000', '--ensemble_strategy', 'rdc_based', '--hdf_path', str(hdf), '--max_rows_per_hdf_file', '100000000', '--samples_rdc_ensemble_tests', '10000', '--ensemble_path', str(model), '--database_name', 'imdb', '--post_sampling_factor', '10', '10', '5', '1', '1', '--ensemble_budget_factor', '5', '--ensemble_max_no_joins', '3', '--pairwise_rdc_path', str(rdc)]),
        ('infer', prefix + ['--evaluate_cardinalities', '--rdc_spn_selection', '--max_variants', '1', '--pairwise_rdc_path', str(rdc), '--target_path', str(output / 'estimates.csv'), '--ensemble_location', str(ensemble), '--query_file_location', str(source / 'benchmarks/job-light/sql/job_light_queries.sql'), '--ground_truth_file_location', str(source / 'benchmarks/job-light/sql/job_light_true_cardinalities.csv')]),
    ]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('method', choices=['factorjoin', 'bayescard', 'deepdb'])
    parser.add_argument('--data', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--python', default=sys.executable)
    parser.add_argument('--plan-only', action='store_true')
    parser.add_argument('--resume', action='store_true', help='Retry failed stages; retain successful stage measurements')
    parser.add_argument('--dependency-path', type=Path, help='Isolated package directory for this artifact')
    parser.add_argument('--stop-after', choices=['preprocess', 'rdc_samples', 'train', 'infer'], help='Stop at a stage boundary; resume later with the same output')
    parser.add_argument('--deepdb-count-database', type=Path, help='Explicitly substitute DuckDB for exact training COUNT queries; record this backend adaptation')
    args = parser.parse_args()
    pins = json.loads((ROOT / 'full_scale_benchmark/sources.json').read_text())
    names = {'factorjoin': 'FactorJoin', 'bayescard': 'BayesCard', 'deepdb': 'DeepDB'}
    pin = pins[names[args.method]]
    original = ROOT / pin['path']
    actual = subprocess.check_output(['git', '-C', str(original), 'rev-parse', 'HEAD'], text=True).strip()
    if actual != pin['commit']:
        raise RuntimeError('Upstream commit differs from sources.json')
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=args.resume)
    source = output / 'source'
    # Export only committed files; never include local monkeypatches or results.
    archive = output / 'source.tar'
    if not args.resume:
        with archive.open('wb') as stream:
            subprocess.run(['git', '-C', str(original), 'archive', 'HEAD'], stdout=stream, check=True)
        source.mkdir()
        subprocess.run(['tar', '-xf', str(archive), '-C', str(source)], check=True)
    # Preserve the venv executable path: resolving its symlink selects system Python.
    stages = recipes(args.method, source, output, args.data.resolve() if args.data else None, os.path.abspath(args.python))
    manifest = {'method': names[args.method], 'source': pin, 'source_archive_sha256': hashlib.sha256(archive.read_bytes()).hexdigest(),
                'track': 'original-artifact-cli', 'stages': [],
                'timing_scope': 'whole CLI stage wall time including interpreter/import/serialization',
                'coverage_verified': False, 'paper_reproduction_complete': False,
                'notes': ['No estimator monkeypatches.', 'DeepDB inference here is interpreted; generated C++ still required for optimized latency.', 'CLI exit success alone does not establish query coverage.']}
    env = os.environ.copy()
    env.update({'OMP_NUM_THREADS': '1', 'OPENBLAS_NUM_THREADS': '1', 'MKL_NUM_THREADS': '1', 'PYTHONHASHSEED': '0'})
    if args.dependency_path:
        env['PYTHONPATH'] = str(args.dependency_path.resolve())
    if args.resume:
        manifest = json.loads((output / 'manifest.json').read_text())
        if manifest['source'] != pin:
            raise RuntimeError('Cannot resume a different artifact version')
    for name, command in stages:
        prior = [s for s in manifest['stages'] if s['name'] == name]
        if prior and prior[-1]['status'] == 'exited_successfully':
            if args.stop_after == name:
                break
            continue
        if args.deepdb_count_database and args.method == 'deepdb' and name == 'train':
            command = [command[0], str(Path(__file__).with_name('deepdb_entry.py')),
                       '--count-database', str(args.deepdb_count_database.resolve()),
                       '--count-log', str(output / 'training_counts.jsonl'),
                       str(source / command[1])] + command[2:]
            manifest['training_count_backend'] = 'DuckDB exact COUNT; original PostgreSQL timing not reproduced'
        record = {'name': name, 'command': command, 'cwd': str(source), 'status': 'planned'}
        record['dependency_path'] = env.get('PYTHONPATH')
        manifest['stages'].append(record)
        if not args.plan_only:
            record['status'] = 'running'
            (output / 'manifest.json').write_text(json.dumps(manifest, indent=2))
            start = time.perf_counter()
            log_path = output / (name + ('.retry' + str(len(prior)) if prior else '') + '.log')
            record['log'] = str(log_path)
            with log_path.open('w') as log:
                result = subprocess.run(command, cwd=source, env=env, stdout=log, stderr=subprocess.STDOUT)
            record.update(wall_seconds=time.perf_counter() - start, exit_code=result.returncode,
                          status='exited_successfully' if result.returncode == 0 else 'failed')
        (output / 'manifest.json').write_text(json.dumps(manifest, indent=2))
        if record['status'] == 'failed':
            raise SystemExit('Upstream stage failed; inspect ' + str(output / (name + '.log')))
        if args.stop_after == name:
            break


if __name__ == '__main__':
    main()
